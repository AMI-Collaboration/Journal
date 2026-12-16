(define (problem ensure_good_lighting_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    lamp - object
    desk - object
  )
  (:init
    (at robot2 desk)
    (at-location lamp desk)
    (inaction robot2)
  )
  (:goal
    (and
      (switch-on robot2 lamp)
    )
  )
)