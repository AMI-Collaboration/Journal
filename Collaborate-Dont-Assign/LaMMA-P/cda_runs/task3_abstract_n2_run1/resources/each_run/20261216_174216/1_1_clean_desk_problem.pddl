(define (problem clean_desk_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    desk - object
  )
  (:init
    (at robot2 desk)
    ;; Removed (inaction robot2) because it prevents action execution.
  )
  (:goal
    (and
      (cleaned robot2 desk)
    )
  )
)