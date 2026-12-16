(define (problem clean_desk_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    desk bedroom - object
  )
  (:init
    (at robot2 bedroom)
    ;; Remove inaction from initialization if you want actions to proceed immediately.
    ;; (inaction robot2) 
  )
  (:goal
    (and
      (cleaned robot2 desk)
    )
  )
)