(define (problem ensure_good_lighting_problem)
  (:domain robot6)
  (:objects
    robot6 - robot
    lamp - object
    bedroom - object
  )
  (:init
    (at robot6 lamp)
    (not (switch-on robot6 lamp))
    (not (inaction robot6)) ; Corrected to ensure the robot is not inaction at the start
  )
  (:goal
    (and
      (switch-on robot6 lamp)
    )
  )
)